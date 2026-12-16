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
    (switch-on robot4 tap) ; Assuming initially the tap is switched on by robot4
  )
  (:goal
    (and
      (switch-off robot4 tap) ; Goal now includes the robot as required by domain's action effect
    )
  )
)