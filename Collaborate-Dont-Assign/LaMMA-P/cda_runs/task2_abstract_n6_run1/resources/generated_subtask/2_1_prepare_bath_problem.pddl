(define (problem prepare_bath_problem)
  (:domain robot4)
  (:objects
    robot4 - robot
    bath - object
    tap - object
  )
  (:init
    (at robot4 bath)
    (not (inaction robot4))
  )
  (:goal
    (and
      (switch-off tap)
    )
  )
)