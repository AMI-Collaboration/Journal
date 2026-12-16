(define (problem dim_living_room_problem)
  (:domain robot2)
  (:objects
    robot2 - robot
    LightSwitch - object
    Lamp - object
    livingRoom - object
  )
  (:init
    (at robot2 livingRoom)
    (at-location LightSwitch livingRoom)
    (at-location Lamp livingRoom)
    (inaction robot2)
  )
  (:goal
    (and
      (switch-off robot2 LightSwitch)
      (switch-on robot2 Lamp)
    )
  )
)