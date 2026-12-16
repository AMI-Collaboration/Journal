(define (problem prepare_bath_problem)
  (:domain robot2)
  (:objects
    robot2 - robot
    bathtub - object
    tap - object
  )
  (:init
    (at robot2 bathtub)
    (inaction robot2)
  )
  (:goal
    (and
      (object-close robot2 tap)
    )
  )
)